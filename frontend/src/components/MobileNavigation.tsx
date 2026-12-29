import { Badge, BottomNavigation, BottomNavigationAction, Paper } from "@mui/material";
import {
  DashboardRounded,
  MoreHorizRounded,
  ReceiptLongRounded,
  ReviewsRounded,
  TrendingUpRounded,
} from "@mui/icons-material";

export type MobileDestination = "dashboard" | "expenses" | "review" | "income";

const destinations: string[] = ["dashboard", "expenses", "review", "income"];

interface MobileNavigationProps {
  page: string;
  reviewCount: number;
  onNavigate: (page: MobileDestination) => void;
  onMore: () => void;
}

export default function MobileNavigation({ page, reviewCount, onNavigate, onMore }: MobileNavigationProps) {
  return (
    <Paper component="nav" aria-label="Main" className="mobile-navigation" elevation={0} square>
      <BottomNavigation
        showLabels
        value={destinations.includes(page) ? page : "more"}
        onChange={(_event, value: MobileDestination | "more") => {
          if (value === "more") {
            onMore();
          } else {
            onNavigate(value);
          }
        }}
        sx={{ bgcolor: "transparent", "& .MuiBottomNavigationAction-root": { minWidth: 0, px: 0.5 } }}
      >
        <BottomNavigationAction value="dashboard" label="Overview" icon={<DashboardRounded />} />
        <BottomNavigationAction value="expenses" label="Expenses" icon={<ReceiptLongRounded />} />
        <BottomNavigationAction
          value="review"
          label="Review"
          icon={<Badge color="error" badgeContent={reviewCount}><ReviewsRounded /></Badge>}
        />
        <BottomNavigationAction value="income" label="Income" icon={<TrendingUpRounded />} />
        <BottomNavigationAction value="more" label="More" icon={<MoreHorizRounded />} />
      </BottomNavigation>
    </Paper>
  );
}
